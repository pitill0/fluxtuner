# SPDX-License-Identifier: MIT
from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing

import pytest

from fluxtuner.core import db
from fluxtuner.core import podcast_store as store
from fluxtuner.core.podcast_rss import PodcastEpisode, PodcastFeed
from fluxtuner.network.podcast_feed import PodcastSnapshot

URL = "https://feed.example/rss"


def episode(key, url=None):
    return PodcastEpisode(
        "guid:" + key, key, key, url or f"https://media.example/{key}.mp3", "audio/mpeg", None, 100
    )


def snapshot(*episodes, etag='"v1"'):
    return PodcastSnapshot(URL, PodcastFeed("Podcast", episodes, 0), etag)


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "podcasts.db"
    db.init_db(path)
    with closing(db.connect(path)) as conn:
        user = db.get_or_create_user(conn, "podcast-a")
        first = db.get_or_create_profile(conn, "first", user_id=user)
        second = db.get_or_create_profile(conn, "second", user_id=user)
        other_user = db.get_or_create_user(conn, "podcast-b")
        other = db.get_or_create_profile(conn, "first", user_id=other_user)
        conn.commit()
        yield conn, user, first, second, other_user, other


def test_follow_refresh_preserves_progress_and_absent_identity(library):
    conn, _, profile, *_ = library
    sub = store.follow(conn, profile, snapshot(episode("one"), episode("two")))
    one, two = store.list_episodes(conn, profile, sub)
    token, position = store.begin_session(conn, profile, one["id"])
    assert position == 0
    assert store.save_progress(conn, profile, one["id"], token, 25, finish=True)
    store.refresh(
        conn,
        profile,
        sub,
        1,
        snapshot(episode("one", "https://media.example/new.mp3"), episode("three"), etag='"v2"'),
    )
    rows = store.list_episodes(conn, profile, sub)
    assert rows[0]["id"] == one["id"]
    assert rows[0]["position_seconds"] == 25
    assert rows[0]["enclosure_url"].endswith("new.mp3")
    assert rows[-1]["id"] == two["id"] and not rows[-1]["present"]
    store.refresh(conn, profile, sub, 2, PodcastSnapshot(URL, None))
    assert store.get_subscription(conn, profile, sub)["etag"] == '"v2"'
    with pytest.raises(ValueError, match="Stale"):
        store.refresh(conn, profile, sub, 2, snapshot())
    assert len(store.list_episodes(conn, profile, sub)) == 3


def test_profile_isolation_and_relational_integrity(library):
    conn, _, profile, second, _, other = library
    sub = store.follow(conn, profile, snapshot(episode("one")))
    item = store.list_episodes(conn, profile, sub)[0]["id"]
    for wrong in (second, other):
        assert store.list_subscriptions(conn, wrong) == []
        with pytest.raises(ValueError):
            store.list_episodes(conn, wrong, sub)
        with pytest.raises(ValueError):
            store.begin_session(conn, wrong, item)
        with pytest.raises(ValueError):
            store.set_listened(conn, wrong, item, True)
        assert not store.unfollow(conn, wrong, sub)
        assert not store.save_progress(conn, wrong, item, "guess", 5)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO podcast_progress(profile_id,episode_id,updated_at) VALUES (?,?,?)",
                (wrong, item, "now"),
            )
    same_url = store.follow(conn, other, snapshot(episode("one")))
    assert same_url != sub


def test_session_generation_and_manual_listened(library):
    conn, _, profile, *_ = library
    sub = store.follow(conn, profile, snapshot(episode("one"), episode("two")))
    first, second = [row["id"] for row in store.list_episodes(conn, profile, sub)]
    old, _ = store.begin_session(conn, profile, first)
    assert store.save_progress(conn, profile, first, old, 12)
    new, _ = store.begin_session(conn, profile, second)
    assert not store.save_progress(conn, profile, first, old, 99, listened=True)
    assert not store.save_progress(conn, profile, first, new, 99)
    assert store.save_progress(conn, profile, second, new, 20, finish=True)
    assert not store.save_progress(conn, profile, second, new, 40)
    retry, position = store.begin_session(conn, profile, first)
    assert position == 12 and retry != old
    store.set_listened(conn, profile, first, True)
    assert store.save_progress(conn, profile, first, retry, 13)
    assert store.list_episodes(conn, profile, sub)[0]["listened"] == 1
    with pytest.raises(ValueError):
        store.save_progress(conn, profile, first, retry, float("nan"))


def test_cascade_profile_user_and_unfollow(library):
    conn, user, profile, second, _, other = library
    for p in (profile, second, other):
        sub = store.follow(conn, p, snapshot(episode("one")))
        store.begin_session(conn, p, store.list_episodes(conn, p, sub)[0]["id"])
    conn.execute("DELETE FROM profiles WHERE id = ?", (profile,))
    assert db.delete_user(conn, user)
    for table in ("podcast_subscriptions", "podcast_episodes", "podcast_progress"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
    sub = store.list_subscriptions(conn, other)[0]["id"]
    assert store.unfollow(conn, other, sub)
    assert not conn.execute("SELECT 1 FROM podcast_progress").fetchall()
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_refresh_failure_rolls_back_without_committing_caller(library):
    conn, _, profile, *_ = library
    sub = store.follow(conn, profile, snapshot(episode("one")))
    conn.commit()
    conn.execute(
        "CREATE TEMP TRIGGER fail_refresh BEFORE INSERT ON podcast_episodes WHEN NEW.identity = 'guid:fail' BEGIN SELECT RAISE(ABORT, 'fixture failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        store.refresh(conn, profile, sub, 1, snapshot(episode("fail")))
    assert store.get_subscription(conn, profile, sub)["revision"] == 1
    assert store.list_episodes(conn, profile, sub)[0]["present"] == 1
    store.unfollow(conn, profile, sub)
    conn.rollback()
    assert store.get_subscription(conn, profile, sub)["revision"] == 1


@pytest.fixture
def schema15(tmp_path):
    path = tmp_path / "schema15.db"
    supplied = os.environ.get("FLUXTUNER_PODCAST_SCHEMA15_FIXTURE")
    if supplied:
        shutil.copyfile(supplied, path)
    else:
        # Portable CI fixture: reconstruct the boundary by removing tables introduced after schema 15.
        db.init_db(path)
        with closing(db.connect(path)) as conn, conn:
            user = db.get_or_create_user(conn, "schema15-fixture")
            profile = db.get_or_create_profile(conn, "preserve", user_id=user)
            station = {"name": "Existing Radio", "url": "https://stream.example.com/existing"}
            db.add_favorite_record(conn, station, profile_id=profile)
            db.add_history_record(conn, station, profile_id=profile)
            conn.execute("DROP TRIGGER web_podcast_session_revoke")
            conn.execute("DROP TRIGGER web_podcast_preview_revoke")
            conn.execute("DROP TABLE web_community_stats_opt_outs")
            conn.execute("DROP TABLE web_public_catalog_stations")
            for table in (
                "web_podcast_sessions",
                "web_podcast_previews",
                "web_podcast_network_limits",
                "podcast_progress",
                "podcast_episodes",
                "podcast_subscriptions",
            ):
                conn.execute(f"DROP TABLE {table}")
            conn.execute("PRAGMA user_version=15")
    return path


def _legacy_rows(conn):
    return {
        table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
        for table in ("profiles", "stations", "favorites", "history_entries")
    }


def test_migration_backup_and_restore(schema15, tmp_path):
    backup = tmp_path / "backup.db"
    with closing(db.connect(schema15)) as old, closing(sqlite3.connect(backup)) as target:
        assert old.execute("PRAGMA user_version").fetchone()[0] == 15
        original = _legacy_rows(old)
        assert original["favorites"] and original["history_entries"]
        old.backup(target)
    db.init_db(schema15)
    db.init_db(schema15)
    with closing(db.connect(schema15)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 18
        assert _legacy_rows(conn) == original
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert "podcast_progress" in db.table_names(conn)
    restored = tmp_path / "restored.db"
    shutil.copyfile(backup, restored)
    with closing(db.connect(restored)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 15
        assert "podcast_progress" not in db.table_names(conn)
        assert _legacy_rows(conn) == original
    db.init_db(restored)
    with closing(db.connect(restored)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 18


def test_migration_failure_rolls_back_ddl_and_version(schema15, monkeypatch):
    original = db._create_podcast_schema

    def fail(conn):
        original(conn)
        raise RuntimeError("injected migration failure")

    monkeypatch.setattr(db, "_create_podcast_schema", fail)
    with pytest.raises(RuntimeError, match="injected"):
        db.init_db(schema15)
    with closing(db.connect(schema15)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 15
        assert "podcast_subscriptions" not in db.table_names(conn)
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_duplicate_snapshot_cannot_silently_merge(library):
    conn, _, profile, *_ = library
    with pytest.raises(ValueError, match="ambiguous"):
        store.follow(conn, profile, snapshot(episode("one"), episode("one")))
    assert store.list_subscriptions(conn, profile) == []


def test_follow_duplicate_is_domain_error_and_preserves_original(library):
    conn, _, profile, *_ = library
    sub = store.follow(conn, profile, snapshot(episode("one")))
    with pytest.raises(ValueError, match="already followed"):
        store.follow(conn, profile, snapshot(episode("two")))
    assert [row["id"] for row in store.list_subscriptions(conn, profile)] == [sub]
    assert store.list_episodes(conn, profile, sub)[0]["identity"] == "guid:one"
